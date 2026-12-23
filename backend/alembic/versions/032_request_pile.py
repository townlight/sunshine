"""Add the request pile tables and list indexes

Revision ID: 032_request_pile
Revises: 031_m365_source_types
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "032_request_pile"
down_revision = "031_m365_source_types"
branch_labels = None
depends_on = None

MAX_ORIGINAL_BYTES = 16 * 1024 * 1024


def upgrade() -> None:
    op.create_table(
        "request_imports",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("source_kind", sa.String(20), nullable=False, server_default="files"),
        sa.Column("source_name", sa.Text(), nullable=False, server_default=""),
        sa.Column("state", sa.String(20), nullable=False, server_default="preview"),
        sa.Column("counts", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("mapping", postgresql.JSONB(), nullable=True),
        sa.Column("columns", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column(
            "source_checksums", postgresql.JSONB(), nullable=False, server_default="[]"
        ),
        sa.Column("mailbox_uidvalidity", sa.BigInteger(), nullable=True),
        sa.Column("mailbox_last_uid", sa.BigInteger(), nullable=True),
        sa.Column("mailbox_host", sa.Text(), nullable=True),
        sa.Column("mailbox_port", sa.Integer(), nullable=True),
        sa.Column("mailbox_username", sa.Text(), nullable=True),
        sa.Column("mailbox_folder", sa.Text(), nullable=True),
        sa.Column(
            "created_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("added_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "source_kind IN ('files', 'mailbox')", name="ck_request_imports_source_kind"
        ),
        sa.CheckConstraint(
            "state IN ('preview', 'added', 'discarded')", name="ck_request_imports_state"
        ),
    )
    op.create_index("ix_request_imports_state", "request_imports", ["state"])
    op.create_index("ix_request_imports_created_at", "request_imports", ["created_at"])

    op.create_table(
        "request_import_rows",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "import_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("request_imports.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("source_name", sa.Text(), nullable=True),
        sa.Column("sender_name", sa.Text(), nullable=True),
        sa.Column("sender_email", sa.Text(), nullable=True),
        sa.Column("sender_phone", sa.Text(), nullable=True),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("date_guessed", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("date_no_time", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("received_text", sa.Text(), nullable=True),
        sa.Column("request_text", sa.Text(), nullable=False, server_default=""),
        sa.Column("message_id", sa.Text(), nullable=True),
        sa.Column("attachment_names", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("source_hash", sa.String(64), nullable=False),
        sa.Column("needs_reading", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("problem", sa.Text(), nullable=True),
        sa.Column("notice", sa.Text(), nullable=True),
        sa.Column("state", sa.String(20), nullable=False, server_default="ready"),
        sa.Column(
            "request_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("records_requests.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("original_bytes", sa.LargeBinary(), nullable=True),
        sa.CheckConstraint(
            "state IN ('ready', 'problem', 'already_here', 'added', 'left_out')",
            name="ck_request_import_rows_state",
        ),
        sa.CheckConstraint(
            f"original_bytes IS NULL OR octet_length(original_bytes) <= {MAX_ORIGINAL_BYTES}",
            name="ck_request_import_rows_original_size",
        ),
    )
    op.create_index(
        "ix_request_import_rows_import_position", "request_import_rows", ["import_id", "position"]
    )
    op.create_index("ix_request_import_rows_state", "request_import_rows", ["state"])
    op.create_index(
        "ix_request_import_rows_source_hash", "request_import_rows", ["source_hash"]
    )
    op.create_index(
        "ix_request_import_rows_message_id", "request_import_rows", ["message_id"]
    )
    op.create_index(
        "ix_request_import_rows_request_id", "request_import_rows", ["request_id"]
    )
    op.create_index(
        "uq_request_import_rows_request_id",
        "request_import_rows",
        ["request_id"],
        unique=True,
        postgresql_where=sa.text("request_id IS NOT NULL"),
    )

    op.create_table(
        "request_piles",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("relation", sa.String(20), nullable=False),
        sa.Column("label", sa.Text(), nullable=False, server_default=""),
        sa.Column("state", sa.String(20), nullable=False, server_default="suggested"),
        sa.Column(
            "decided_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.CheckConstraint(
            "relation IN ('same_request', 'same_subject')", name="ck_request_piles_relation"
        ),
        sa.CheckConstraint(
            "state IN ('suggested', 'confirmed', 'dismissed')", name="ck_request_piles_state"
        ),
    )
    op.create_index("ix_request_piles_state_relation", "request_piles", ["state", "relation"])

    op.create_table(
        "request_pile_members",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "pile_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("request_piles.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "request_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("records_requests.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("relation", sa.String(20), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("state", sa.String(20), nullable=False, server_default="suggested"),
        sa.CheckConstraint(
            "state IN ('suggested', 'confirmed', 'removed')",
            name="ck_request_pile_members_state",
        ),
        sa.CheckConstraint(
            "relation IN ('same_request', 'same_subject')",
            name="ck_request_pile_members_relation",
        ),
    )
    op.create_index(
        "ix_request_pile_members_request_state", "request_pile_members", ["request_id", "state"]
    )
    op.create_index(
        "uq_request_pile_members_live",
        "request_pile_members",
        ["pile_id", "request_id"],
        unique=True,
        postgresql_where=sa.text("state <> 'removed'"),
    )

    op.create_table(
        "request_marks",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "request_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("records_requests.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("evidence", postgresql.JSONB(), nullable=True),
        sa.Column("state", sa.String(20), nullable=False, server_default="suggested"),
        sa.Column(
            "decided_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "kind IN ('too_vague', 'not_kept', 'needs_reading')", name="ck_request_marks_kind"
        ),
        sa.CheckConstraint(
            "state IN ('suggested', 'confirmed', 'dismissed')", name="ck_request_marks_state"
        ),
    )
    op.create_index("ix_request_marks_request_state", "request_marks", ["request_id", "state"])

    op.create_table(
        "request_pile_settings",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("singleton", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("rule_id", sa.Text(), nullable=False, server_default=""),
        sa.Column("timezone", sa.Text(), nullable=False, server_default=""),
        sa.Column("after_hours_cutoff", sa.Time(), nullable=True),
        sa.Column(
            "count_only_open_weekdays", sa.Boolean(), nullable=False, server_default="false"
        ),
        sa.Column("open_weekdays", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("closed_dates", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("not_kept", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("mailbox_host", sa.Text(), nullable=True),
        sa.Column("mailbox_port", sa.Integer(), nullable=True),
        sa.Column("mailbox_username", sa.Text(), nullable=True),
        sa.Column("mailbox_folder", sa.Text(), nullable=True),
        sa.Column("mailbox_password", postgresql.JSONB(), nullable=True),
        sa.Column("mailbox_uidvalidity", sa.BigInteger(), nullable=True),
        sa.Column("mailbox_last_uid", sa.BigInteger(), nullable=True),
        sa.Column("mailbox_last_read_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("mailbox_last_problem", sa.Text(), nullable=True),
        sa.Column(
            "updated_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("version >= 1", name="ck_request_pile_settings_version"),
        sa.CheckConstraint("singleton = 1", name="ck_request_pile_settings_singleton"),
    )
    op.create_index(
        "uq_request_pile_settings_singleton",
        "request_pile_settings",
        ["singleton"],
        unique=True,
    )

    op.create_index(
        "ix_records_requests_deadline_status",
        "records_requests",
        ["statutory_deadline", "status"],
    )


def downgrade() -> None:
    op.drop_index("ix_records_requests_deadline_status", table_name="records_requests")
    op.drop_index("uq_request_pile_settings_singleton", table_name="request_pile_settings")
    op.drop_table("request_pile_settings")
    op.drop_index("ix_request_marks_request_state", table_name="request_marks")
    op.drop_table("request_marks")
    op.drop_index("uq_request_pile_members_live", table_name="request_pile_members")
    op.drop_index("ix_request_pile_members_request_state", table_name="request_pile_members")
    op.drop_table("request_pile_members")
    op.drop_index("ix_request_piles_state_relation", table_name="request_piles")
    op.drop_table("request_piles")
    op.drop_index("uq_request_import_rows_request_id", table_name="request_import_rows")
    op.drop_index("ix_request_import_rows_request_id", table_name="request_import_rows")
    op.drop_index("ix_request_import_rows_message_id", table_name="request_import_rows")
    op.drop_index("ix_request_import_rows_source_hash", table_name="request_import_rows")
    op.drop_index("ix_request_import_rows_state", table_name="request_import_rows")
    op.drop_index("ix_request_import_rows_import_position", table_name="request_import_rows")
    op.drop_table("request_import_rows")
    op.drop_index("ix_request_imports_created_at", table_name="request_imports")
    op.drop_index("ix_request_imports_state", table_name="request_imports")
    op.drop_table("request_imports")

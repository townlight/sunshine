"""Add SharePoint and Microsoft 365 mail source types

Revision ID: 031_m365_source_types
Revises: 030_request_version
"""

from alembic import op

revision = "031_m365_source_types"
down_revision = "030_request_version"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # source_type is a shared enum; ADD VALUE IF NOT EXISTS is idempotent, so a
    # townlight_core baseline that already declares these values still upgrades cleanly.
    # Both connectors ingest files, so documents keep the binary (source_id, file_hash)
    # dedup index from 014; no index change is needed.
    op.execute("ALTER TYPE source_type ADD VALUE IF NOT EXISTS 'sharepoint'")
    op.execute("ALTER TYPE source_type ADD VALUE IF NOT EXISTS 'm365_mail'")


def downgrade() -> None:
    # PostgreSQL enum values cannot be removed; downgrade is a no-op.
    pass

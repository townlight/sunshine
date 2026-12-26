"""Add requests from the town website: private links, receipts and what a person put on a page

Revision ID: 036_records_website
Revises: 035_release_reuse
"""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, UUID

from alembic import op

revision = "036_records_website"
down_revision = "035_release_reuse"
branch_labels = None
depends_on = None

_SETTINGS = "request_pile_settings"
_CONTACT = "ck_request_pile_settings_website_contact"


def _id(name, target=None, **options):
    return sa.Column(name, UUID(as_uuid=True), *([sa.ForeignKey(target)] if target else []),
                     **options)


def _time(name, **options):
    return sa.Column(name, sa.DateTime(timezone=True), **options)


def upgrade() -> None:
    # No row is made for an old request: only a request from the website has a private page.
    op.create_table(
        "request_web_access",
        _id("request_id", "records_requests.id", primary_key=True),
        _id("command_id", nullable=False, unique=True),
        sa.Column("token_sha256", sa.String(64), nullable=False, unique=True),
        _time("received_at", nullable=False),
        _time("created_at", nullable=False, server_default=sa.func.now()),
        _time("token_changed_at"),
        _id("token_changed_by", "users.id"),
        _time("sorted_at"),
    )
    op.create_index("ix_request_web_access_sorted_at", "request_web_access", ["sorted_at"])
    op.create_table(
        "request_web_closed_links",
        sa.Column("token_sha256", sa.String(64), primary_key=True),
        _id("request_id", "records_requests.id", nullable=False),
        _time("closed_at", nullable=False),
    )
    op.create_index("ix_request_web_closed_links_request_id", "request_web_closed_links",
                    ["request_id"])
    op.create_index("ix_request_web_closed_links_closed_at", "request_web_closed_links",
                    ["closed_at"])
    op.create_table(
        "request_web_receipts",
        _id("command_id", primary_key=True),
        sa.Column("fingerprint", sa.String(64), nullable=False),
        sa.Column("result", JSONB(), nullable=False),
        _time("created_at", nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_request_web_receipts_created_at", "request_web_receipts", ["created_at"])
    op.create_table(
        "request_web_releases",
        _id("id", primary_key=True),
        _id("request_id", "request_web_access.request_id", nullable=False),
        sa.Column("kind", sa.String(10), nullable=False),
        _id("release_copy_id", "request_release_copies.id"),
        sa.Column("file_name", sa.Text(), nullable=False, server_default=""),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        _id("released_by", "users.id", nullable=False),
        _time("released_at", nullable=False),
        _time("available_until", nullable=False),
        _id("withdrawn_by", "users.id"),
        _time("withdrawn_at"),
        sa.Column("withdraw_reason", sa.Text(), nullable=False, server_default=""),
        _time("first_sent_at"),
        _time("last_sent_at"),
        sa.CheckConstraint("kind IN ('answer', 'file')", name="ck_request_web_releases_kind"),
        sa.CheckConstraint("(kind = 'file') = (release_copy_id IS NOT NULL)",
                           name="ck_request_web_releases_copy"),
        sa.CheckConstraint("sha256 ~ '^[0-9a-f]{64}$' AND size_bytes >= 0",
                           name="ck_request_web_releases_bytes"),
        sa.CheckConstraint("available_until > released_at", name="ck_request_web_releases_until"),
        sa.CheckConstraint(
            "(withdrawn_at IS NULL AND withdrawn_by IS NULL AND withdraw_reason = '') OR "
            "(withdrawn_at IS NOT NULL AND withdrawn_by IS NOT NULL "
            "AND btrim(withdraw_reason) <> '')", name="ck_request_web_releases_withdrawal"),
    )
    op.create_index("ix_request_web_releases_request_id", "request_web_releases", ["request_id"])
    op.create_index("ix_request_web_releases_release_copy_id", "request_web_releases",
                    ["release_copy_id"])

    # Off until a person turns it on.
    op.add_column(_SETTINGS, sa.Column(
        "website_on", sa.Boolean(), nullable=False, server_default="false"))
    op.add_column(_SETTINGS, sa.Column(
        "website_contact", sa.Text(), nullable=False, server_default=""))
    op.add_column(_SETTINGS, sa.Column(
        "website_version", sa.Integer(), nullable=False, server_default="1"))
    # New requests count one up, and the saved piles remember the count that they know.
    for name in ("piles_wanted", "piles_done"):
        op.add_column(_SETTINGS, sa.Column(
            name, sa.Integer(), nullable=False, server_default="0"))
    op.add_column(_SETTINGS, _time("piles_saved_at"))
    op.create_check_constraint(
        _CONTACT, _SETTINGS, "NOT website_on OR btrim(website_contact) <> ''")


def downgrade() -> None:
    if op.get_bind().scalar(sa.text(
        "SELECT EXISTS(SELECT 1 FROM request_web_access) "
        "OR EXISTS(SELECT 1 FROM request_web_receipts)"
    )):
        raise RuntimeError("Requests from the website exist; preserve them and repair forward.")
    op.drop_constraint(_CONTACT, _SETTINGS, type_="check")
    for column in ("piles_saved_at", "piles_done", "piles_wanted",
                   "website_version", "website_contact", "website_on"):
        op.drop_column(_SETTINGS, column)
    for table in ("request_web_releases", "request_web_receipts", "request_web_closed_links",
                  "request_web_access"):
        op.drop_table(table)

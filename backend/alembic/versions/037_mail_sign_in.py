"""Add the Microsoft 365 and Google sign-in for the request mailbox

Revision ID: 037_mail_sign_in
Revises: 036_records_website
"""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "037_mail_sign_in"
down_revision = "036_records_website"
branch_labels = None
depends_on = None

_SETTINGS = "request_pile_settings"
_IMPORTS = "request_imports"
_KIND = "ck_request_pile_settings_mailbox_kind"
_TOKEN = "ck_request_pile_settings_mailbox_token"


def upgrade() -> None:
    # An existing mailbox stays what it is: a mail server with a password.
    op.add_column(_SETTINGS, sa.Column(
        "mailbox_kind", sa.String(20), nullable=False, server_default="imap"))
    for name in ("mailbox_client_id", "mailbox_tenant_id", "mailbox_address",
                 "mailbox_signed_in_as"):
        op.add_column(_SETTINGS, sa.Column(name, sa.Text()))
    op.add_column(_SETTINGS, sa.Column(
        "mailbox_shared", sa.Boolean(), nullable=False, server_default="false"))
    op.add_column(_SETTINGS, sa.Column("mailbox_signed_in_at", sa.DateTime(timezone=True)))
    # Only what `encrypt_json` made.
    op.add_column(_SETTINGS, sa.Column("mailbox_token", JSONB(none_as_null=True)))
    op.add_column(_SETTINGS, sa.Column("mailbox_read_from", sa.Date()))
    op.create_check_constraint(
        _KIND, _SETTINGS, "mailbox_kind IN ('imap', 'microsoft', 'google')")
    op.create_check_constraint(
        _TOKEN, _SETTINGS, "mailbox_token IS NULL OR mailbox_kind <> 'imap'")

    op.add_column(_IMPORTS, sa.Column("mailbox_kind", sa.String(20)))
    op.add_column(_IMPORTS, sa.Column("mailbox_keys", JSONB(none_as_null=True)))
    op.add_column(_IMPORTS, sa.Column("mailbox_next_read_from", sa.Date()))

    op.create_table(
        "request_mail_seen",
        sa.Column("mailbox_key", sa.String(64), primary_key=True),
        sa.Column("message_key", sa.Text(), primary_key=True),
        sa.Column("added_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.now()),
    )


def downgrade() -> None:
    if op.get_bind().scalar(sa.text(
        "SELECT EXISTS(SELECT 1 FROM request_mail_seen) "
        "OR EXISTS(SELECT 1 FROM request_pile_settings WHERE mailbox_kind <> 'imap')"
    )):
        raise RuntimeError("A mailbox sign-in was used; preserve its marks and repair forward.")
    op.drop_table("request_mail_seen")
    for column in ("mailbox_next_read_from", "mailbox_keys", "mailbox_kind"):
        op.drop_column(_IMPORTS, column)
    op.drop_constraint(_TOKEN, _SETTINGS, type_="check")
    op.drop_constraint(_KIND, _SETTINGS, type_="check")
    for column in ("mailbox_read_from", "mailbox_token", "mailbox_signed_in_at",
                   "mailbox_shared", "mailbox_signed_in_as", "mailbox_address",
                   "mailbox_tenant_id", "mailbox_client_id", "mailbox_kind"):
        op.drop_column(_SETTINGS, column)

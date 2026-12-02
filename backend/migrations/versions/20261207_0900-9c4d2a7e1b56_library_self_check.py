"""Library: self-check machines (SIP2)

Self-check machines, payment kiosks and proxy servers speak SIP2 to a
library system. Madrona now has a SIP2 server (app/sip2/), and each such
client has an account:

- library.self_check_accounts: its name, a login Madrona makes (unique on
  the server) and its password's hash; the networks it may sign in from;
  what it may do (lend and renew, take returns, take payments); whether it
  needs the patron's PIN and may be told their contact details; how the
  library is named to it; its character set.
- loans.lent_at_self_check_id and returned_at_self_check_id: a loan made,
  or ended, at a machine rather than by staff.

Revision ID: 9c4d2a7e1b56
Revises: 5b2e9c4f7a18
Create Date: 2026-12-07 09:00:00
"""
# MADRONA_MIGRATION_STRATEGY: owner
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "9c4d2a7e1b56"
down_revision: Union[str, None] = "5b2e9c4f7a18"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_LOAN_COLUMNS = ("lent_at_self_check_id", "returned_at_self_check_id")


def _exists(table: str, column: str | None = None) -> bool:
    # On a fresh database the consolidated migration builds every table from
    # the current models, so these may already be there.
    if column is None:
        return op.get_bind().execute(
            sa.text("SELECT to_regclass(:t)"), {"t": f"library.{table}"},
        ).scalar() is not None
    return bool(op.get_bind().execute(sa.text(
        "SELECT 1 FROM information_schema.columns "
        "WHERE table_schema = 'library' AND table_name = :t AND column_name = :c"
    ), {"t": table, "c": column}).scalar())


def _user(name: str) -> sa.Column:
    return sa.Column(name, sa.UUID(as_uuid=True), sa.ForeignKey("users.user_id", ondelete="SET NULL"), nullable=True)


def upgrade() -> None:
    if not _exists("self_check_accounts"):
        op.create_table(
            "self_check_accounts",
            sa.Column("self_check_account_id", sa.UUID(as_uuid=True), primary_key=True,
                      server_default=sa.text("gen_random_uuid()")),
            sa.Column("organization_id", sa.UUID(as_uuid=True),
                      sa.ForeignKey("organizations.organization_id", ondelete="CASCADE"), nullable=False),
            sa.Column("name", sa.String(200), nullable=False),
            sa.Column("login", sa.String(64), nullable=False),
            sa.Column("password_hash", sa.String(100), nullable=False),
            sa.Column("institution_id", sa.String(64), nullable=True),
            sa.Column("may_lend", sa.Boolean, nullable=False, server_default=sa.text("true")),
            sa.Column("may_take_returns", sa.Boolean, nullable=False, server_default=sa.text("true")),
            sa.Column("may_take_payments", sa.Boolean, nullable=False, server_default=sa.text("false")),
            sa.Column("requires_pin", sa.Boolean, nullable=False, server_default=sa.text("true")),
            sa.Column("shares_contact", sa.Boolean, nullable=False, server_default=sa.text("false")),
            sa.Column("encoding", sa.String(16), nullable=False, server_default=sa.text("'utf-8'")),
            sa.Column("allowed_networks", sa.ARRAY(sa.String(64)), nullable=False,
                      server_default=sa.text("'{}'::varchar[]")),
            sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.text("true")),
            sa.Column("last_signed_in_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("last_signed_in_from", sa.String(64), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
            _user("created_by"),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
            _user("updated_by"),
            sa.CheckConstraint("encoding IN ('utf-8', 'cp850', 'latin-1')", name="check_self_check_accounts_encoding"),
            sa.CheckConstraint("login ~ '^[a-z0-9]{6,64}$'", name="check_self_check_accounts_login"),
            schema="library",
        )
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_self_check_accounts_login "
        "ON library.self_check_accounts (lower(login))"
    )
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_self_check_accounts_org_name "
        "ON library.self_check_accounts (organization_id, lower(name))"
    )
    for column in _LOAN_COLUMNS:
        if not _exists("loans", column):
            op.add_column(
                "loans",
                sa.Column(
                    column, sa.UUID(as_uuid=True),
                    sa.ForeignKey("library.self_check_accounts.self_check_account_id", ondelete="SET NULL"),
                    nullable=True,
                ),
                schema="library",
            )


def downgrade() -> None:
    for column in reversed(_LOAN_COLUMNS):
        op.execute(f"ALTER TABLE library.loans DROP COLUMN IF EXISTS {column}")
    op.execute("DROP TABLE IF EXISTS library.self_check_accounts")

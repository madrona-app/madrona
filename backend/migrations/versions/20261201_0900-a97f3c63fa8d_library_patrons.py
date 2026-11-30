"""Library: patrons and patron categories, and the permissions for them

A patron is someone registered to use the library (a researcher in the
reading room now, a borrower once lending exists), in one of the library's
own patron categories. Category names are unique in a library whatever their
case, and so are codes; so are patrons' card numbers.

Patrons are personal data, so they have their own permissions:
library.patrons.view, .edit (register, change, keep the categories) and
.delete. They are granted to the registrar and admin system roles only, as
the seed grants them (the platform admin inherits the admin's). No custom
role gets them until an administrator says so.

Revision ID: a97f3c63fa8d
Revises: c7a2f4e19b30
Create Date: 2026-12-01 09:00:00
"""
# MADRONA_MIGRATION_STRATEGY: owner
import uuid
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "a97f3c63fa8d"
down_revision: Union[str, None] = "c7a2f4e19b30"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Same namespace as seeds/seed_roles_and_permissions.py _registry_backfill,
# so a fresh install and a migrated one give each permission the same id.
_PERMISSION_ID_NAMESPACE = uuid.UUID("6ba7b810-9dad-11d1-80b4-00c04fd430c8")

# (key, action, display_name, description): mirrors app/permissions/metadata.py
_PERMISSIONS = (
    ("library.patrons.view", "patrons_view", "View Library Patrons",
     "View library patrons: who they are and how to reach them"),
    ("library.patrons.edit", "patrons_edit", "Register Library Patrons",
     "Register library patrons, change them, and keep the patron categories"),
    ("library.patrons.delete", "patrons_delete", "Delete Library Patrons", "Delete library patrons"),
)
_GRANT_ROLES = ("registrar", "admin")


def _exists(table: str) -> bool:
    # On a fresh database the consolidated migration builds every table from
    # the current models, so these may already be there.
    return op.get_bind().execute(sa.text("SELECT to_regclass(:t)"), {"t": f"library.{table}"}).scalar() is not None


def _user_fk(name: str) -> sa.Column:
    return sa.Column(name, sa.UUID(as_uuid=True), sa.ForeignKey("users.user_id", ondelete="SET NULL"), nullable=True)


def _org_fk() -> sa.Column:
    return sa.Column(
        "organization_id", sa.UUID(as_uuid=True),
        sa.ForeignKey("organizations.organization_id", ondelete="CASCADE"), nullable=False,
    )


def _timestamps() -> tuple[sa.Column, sa.Column]:
    return (
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )


def upgrade() -> None:
    if not _exists("patron_categories"):
        op.create_table(
            "patron_categories",
            sa.Column(
                "patron_category_id", sa.UUID(as_uuid=True), primary_key=True,
                server_default=sa.text("gen_random_uuid()"),
            ),
            _org_fk(),
            sa.Column("registration_months", sa.Integer(), nullable=True),
            _user_fk("created_by"),
            _user_fk("updated_by"),
            sa.Column("name", sa.String(100), nullable=False),
            sa.Column("code", sa.String(50), nullable=True),
            sa.Column("description", sa.Text(), nullable=True),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
            sa.Column("sort_order", sa.Integer(), nullable=False, server_default=sa.text("0")),
            *_timestamps(),
            sa.CheckConstraint(
                "registration_months IS NULL OR registration_months BETWEEN 1 AND 1200",
                name="check_patron_categories_registration_months",
            ),
            schema="library",
        )
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_patron_categories_org_name "
        "ON library.patron_categories (organization_id, lower(name))"
    )
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_patron_categories_org_code "
        "ON library.patron_categories (organization_id, lower(code)) WHERE code IS NOT NULL"
    )

    if not _exists("patrons"):
        op.create_table(
            "patrons",
            sa.Column("patron_id", sa.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
            _org_fk(),
            sa.Column("card_number", sa.String(64), nullable=True),
            sa.Column("family_name", sa.String(200), nullable=False),
            sa.Column("given_names", sa.String(200), nullable=True),
            sa.Column("email", sa.String(320), nullable=True),
            sa.Column("phone", sa.String(50), nullable=True),
            sa.Column("address", sa.Text(), nullable=True),
            sa.Column("affiliation", sa.String(300), nullable=True),
            sa.Column("research_topic", sa.Text(), nullable=True),
            # No ON DELETE: a category patrons have cannot be deleted, and the
            # check waits for the end of the statement, so deleting an
            # organization takes its patrons and categories together.
            sa.Column(
                "category_id", sa.UUID(as_uuid=True),
                sa.ForeignKey("library.patron_categories.patron_category_id"), nullable=True,
            ),
            sa.Column("registered_on", sa.Date(), nullable=False, server_default=sa.text("CURRENT_DATE")),
            sa.Column("expires_on", sa.Date(), nullable=True),
            sa.Column("identity_checked_on", sa.Date(), nullable=True),
            sa.Column("rules_accepted_on", sa.Date(), nullable=True),
            sa.Column("notes", sa.Text(), nullable=True),
            *_timestamps(),
            _user_fk("created_by"),
            _user_fk("updated_by"),
            sa.CheckConstraint(
                "expires_on IS NULL OR expires_on >= registered_on",
                name="check_patrons_expires_after_registered",
            ),
            schema="library",
        )
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_patrons_org_card_number "
        "ON library.patrons (organization_id, lower(card_number)) WHERE card_number IS NOT NULL"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_patrons_org_name "
        "ON library.patrons (organization_id, lower(family_name), lower(given_names))"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_patrons_category ON library.patrons (category_id) "
        "WHERE category_id IS NOT NULL"
    )

    conn = op.get_bind()
    for key, action, display_name, description in _PERMISSIONS:
        conn.execute(sa.text("""
            INSERT INTO permissions (permission_id, permission_key, scope, action, display_name, description)
            VALUES (:pid, :key, 'library', :action, :display_name, :description)
            ON CONFLICT (permission_key) DO NOTHING
        """), {
            "pid": str(uuid.uuid5(_PERMISSION_ID_NAMESPACE, key)),
            "key": key,
            "action": action,
            "display_name": display_name,
            "description": description,
        })
        conn.execute(sa.text("""
            INSERT INTO role_permissions (role_id, permission_id, created_at)
            SELECT r.role_id, p.permission_id, now()
            FROM roles r
            CROSS JOIN (SELECT permission_id FROM permissions WHERE permission_key = :key) p
            WHERE r.is_system = true AND r.role_key = ANY(:roles)
            ON CONFLICT (role_id, permission_id) DO NOTHING
        """), {"key": key, "roles": list(_GRANT_ROLES)})


def downgrade() -> None:
    conn = op.get_bind()
    keys = [key for key, *_ in _PERMISSIONS]
    conn.execute(sa.text("""
        DELETE FROM role_permissions
        WHERE permission_id IN (SELECT permission_id FROM permissions WHERE permission_key = ANY(:keys))
    """), {"keys": keys})
    conn.execute(sa.text("DELETE FROM permissions WHERE permission_key = ANY(:keys)"), {"keys": keys})
    op.execute("DROP TABLE IF EXISTS library.patrons")
    op.execute("DROP TABLE IF EXISTS library.patron_categories")
